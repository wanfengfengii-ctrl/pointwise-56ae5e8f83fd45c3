from tests.reply_fixtures import TwoNodeCase, http_json


class ReplyRoundTests(TwoNodeCase):
    def test_interrupted_withdraw_keeps_first_answer(self):
        opened = self.opened
        self.install()
        first = self.answer(1)
        self.assertEqual(first['text'], '那座桥')
        # 同参重投领取同一原执，不添实读。
        self.assertEqual(self.answer(1, request='answer-1'), first)
        # 未带端口无法核定 -> 202。
        self.collect(request='pending', port=False, status=202)
        # 带端口只核回首答，本轮仍未结清 -> 202。
        partial = self.collect(request='partial', status=202)
        self.assertEqual(partial['error']['detail']['status'], 'open')
        withdrawn = self.withdraw()
        self.assertEqual(withdrawn['status'], 'withdrawn')
        self.assertEqual(withdrawn['spoken']['text'], self.withdraw_interrupted)
        # 撤问成功后迟到的次答不得出声。
        late = self.answer(2, request='late', status=409)
        self.assertEqual(late['error']['code'], 'reply_returned')
        book = self.resume_and_close()
        self.assertEqual([(e['seq'], e['text'], e['origin']['kind']) for e in book['entries']], [
            (1, '请说说那座桥', 'body'),
            (2, '那座桥', 'reply_answer'),
            (3, '我们先讲到这里', 'reply_withdraw'),
            (4, '接回正文', 'body'),
        ])
        answer_entry, withdraw_entry = book['entries'][1], book['entries'][2]
        self.assertEqual(answer_entry['origin']['source'], 'device')
        self.assertEqual(answer_entry['origin']['slot'], opened['slot'])
        self.assertEqual(answer_entry['origin']['part'], 1)
        self.assertEqual(answer_entry['reader'], self.device)
        self.assertEqual(withdraw_entry['origin']['source'], 'main')
        self.assertIsNone(withdraw_entry['origin']['part'])
        self.assertEqual(withdraw_entry['reader'], '主持人')
        self.assertIn('proof', answer_entry['origin'])
        self.assertIn('proof', withdraw_entry['origin'])

    def test_unanswered_withdraw_phrase(self):
        self.opened
        self.install()
        withdrawn = self.withdraw()
        self.assertEqual(withdrawn['spoken']['text'], self.withdraw_unanswered)
        self.answer(1, status=409)
        book = self.resume_and_close()
        self.assertEqual([e['text'] for e in book['entries']],
                         ['请说说那座桥', '这题先略过', '接回正文'])

    def test_full_answers_collect_and_withdraw_refusal(self):
        self.opened
        self.install()
        self.answer(1)
        self.answer(2)
        collected = self.collect()
        self.assertEqual(collected['status'], 'answered')
        refused = self.withdraw(status=409)
        self.assertEqual(refused['error']['code'], 'reply_withdraw_refused')
        book = self.resume_and_close()
        self.assertEqual([e['text'] for e in book['entries']],
                         ['请说说那座桥', '那座桥', '是木工们一起修的', '接回正文'])
        # 场册在提问和续读正文之间保留两次原答。
        self.assertEqual([e['origin']['part'] for e in book['entries'][1:3]], [1, 2])

    def test_withdraw_race_second_answer_syncs_then_refuses(self):
        self.opened
        self.install()
        self.answer(1)
        self.answer(2)
        refused = self.withdraw(status=409)
        self.assertEqual(refused['error']['code'], 'reply_withdraw_refused')
        view = self.main_view()
        self.assertEqual(view['status'], 'answered')
        self.assertEqual([x['text'] for x in view['spoken']],
                         ['那座桥', '是木工们一起修的'])
        book = self.resume_and_close()
        self.assertEqual([e['text'] for e in book['entries']],
                         ['请说说那座桥', '那座桥', '是木工们一起修的', '接回正文'])

    def test_floor_blocked_until_settled(self):
        self.opened
        for path, body in (
            ('/next', {'session': self.session, 'request': 'b1', 'role': 'host'}),
            ('/close', {'session': self.session, 'request': 'b2'}),
        ):
            blocked = self.call(self.main, path, body, status=202)
            self.assertEqual(blocked['error']['code'], 'reply_pending')
            self.assertEqual(blocked['error']['detail']['slot'], self.opened['slot'])
        self.install()
        self.answer(1)
        # 仍待核（只答一句、未撤问），继续 202。
        blocked = self.call(self.main, '/next',
                            {'session': self.session, 'request': 'b3', 'role': 'host'}, status=202)
        self.assertEqual(blocked['error']['code'], 'reply_pending')
        self.withdraw()
        # 结清后从原正文待领点接续。
        resume = self.call(self.main, '/next',
                           {'session': self.session, 'request': 'go', 'role': 'host'})
        self.assertEqual(resume['text'], '接回正文')

    def test_restart_persists_both_ends(self):
        opened = self.opened
        self.install()
        first = self.answer(1)
        self.collect(status=202)
        self.restart_main()
        self.restart_guest()
        # 两端持久数据都在，重开不添实读。
        view = self.main_view()
        self.assertEqual([x['text'] for x in view['spoken']], ['那座桥'])
        device = self.device_view()
        self.assertEqual(device['status'], 'open')
        replay = self.answer(1, request='answer-1')
        self.assertEqual(replay, first)
        # 可换端口（同库新进程即新端口），端口变化不影响业务参数。
        withdrawn = self.withdraw(request='withdraw-2')
        self.assertEqual(withdrawn['spoken']['text'], self.withdraw_interrupted)
        book = self.resume_and_close()
        self.assertEqual([e['text'] for e in book['entries']],
                         ['请说说那座桥', '那座桥', '我们先讲到这里', '接回正文'])

    def test_request_conflict_and_replay_semantics(self):
        self.opened
        self.install()
        self.answer(1)
        self.answer(2)
        self.collect(request='settled')
        # 同号改参 -> 409。
        conflict = self.withdraw(request='settled', status=409)
        self.assertEqual(conflict['error']['code'], 'request_conflict')
        # 同号同参复领原结果。
        again = self.collect(request='settled')
        self.assertEqual(again['status'], 'answered')

    def test_transient_pending_is_not_booked(self):
        # 单独开一轮未开口的问答，撤问缺端口时 202 且不入请求账。
        question = self.ask_question(request='q2')
        opened = self.open_slot(request='slot-2', question_seq=question['seq'])
        self.install(opened=opened, request='install-2')
        first = self.call(self.main, '/reply-slot',
                          {'action': 'withdraw', 'session': self.session, 'request': 'retry',
                           'slot': opened['slot']}, status=202)
        self.assertEqual(first['error']['code'], 'reply_pending')
        # 同号补上端口可继续办理并成功（202 未占用请求号）。
        done = self.call(self.main, '/reply-slot',
                         {'action': 'withdraw', 'session': self.session, 'request': 'retry',
                          'slot': opened['slot'], 'peer_port': self.guest})
        self.assertEqual(done['spoken']['text'], self.withdraw_unanswered)

    def test_answer_order_and_device_guard(self):
        self.opened
        # 未装单先答 -> 404。
        self.assertEqual(self.answer(1, status=404)['error']['code'], 'reply_slot_not_found')
        self.install()
        # 必须先读首句。
        self.assertEqual(self.answer(2, status=409)['error']['code'], 'reply_answer_out_of_order')
        self.answer(1)
        # 已读首句后同 part 换号重投失格。
        self.assertEqual(self.answer(1, request='dup', status=409)['error']['code'],
                         'reply_answer_conflict')
        self.answer(2)
        # 次答已实读，席端退回失格。
        returned = self.call(self.guest, '/reply-device',
                             {'action': 'return', 'session': self.session,
                              'slot': self.opened['slot'], 'device': self.device,
                              'request': 'ret'}, status=409)
        self.assertEqual(returned['error']['code'], 'reply_return_rejected')

    def test_install_conflict_and_late_reinstall(self):
        self.opened
        good = self.opened['order']
        # 席号与原单不符 -> 409。
        self.install(order=good, device='other-device', status=409)
        self.install()
        # 装妥后改单重投 -> 409，且不能恢复资格。
        changed = dict(good)
        changed['answers'] = ['改', '单']
        self.install(order=changed, request='reinstall', status=409)
        device = self.device_view()
        self.assertEqual(device['status'], 'open')

    def test_open_validation_and_one_round_per_session(self):
        # question_seq 必须存在且为最近一条普通正文实读。
        question = self.ask_question(request='qq')
        missing = self.call(self.main, '/reply-slot',
                            {'action': 'open', 'session': self.session, 'request': 'bad',
                             'question_seq': question['seq'] + 10, 'device': self.device,
                             'answers': self.answers,
                             'withdraw_unanswered': self.withdraw_unanswered,
                             'withdraw_interrupted': self.withdraw_interrupted}, status=409)
        self.assertEqual(missing['error']['code'], 'reply_question_invalid')
        opened = self.call(self.main, '/reply-slot',
                           {'action': 'open', 'session': self.session, 'request': 'first',
                            'question_seq': question['seq'], 'device': self.device,
                            'answers': self.answers,
                            'withdraw_unanswered': self.withdraw_unanswered,
                            'withdraw_interrupted': self.withdraw_interrupted})
        # 每场只办一轮：再开（同参）复领原单；改参 409。
        replay = self.call(self.main, '/reply-slot',
                           {'action': 'open', 'session': self.session, 'request': 'again',
                            'question_seq': question['seq'], 'device': self.device,
                            'answers': self.answers,
                            'withdraw_unanswered': self.withdraw_unanswered,
                            'withdraw_interrupted': self.withdraw_interrupted})
        self.assertEqual(replay['slot'], opened['slot'])
        changed = self.call(self.main, '/reply-slot',
                            {'action': 'open', 'session': self.session, 'request': 'changed',
                             'question_seq': question['seq'], 'device': self.device,
                             'answers': ['a', 'b'],
                             'withdraw_unanswered': self.withdraw_unanswered,
                             'withdraw_interrupted': self.withdraw_interrupted}, status=409)
        self.assertEqual(changed['error']['code'], 'reply_slot_conflict')

    def test_invalid_params_and_unknown_references(self):
        # 无效参数 400。
        invalid = self.call(self.main, '/reply-slot',
                            {'action': 'open', 'session': self.session, 'request': 'x',
                             'question_seq': 'one', 'device': self.device,
                             'answers': ['a', 'b'],
                             'withdraw_unanswered': self.withdraw_unanswered,
                             'withdraw_interrupted': self.withdraw_interrupted}, status=400)
        self.assertEqual(invalid['error']['code'], 'invalid_param')
        bad_answers = self.call(self.main, '/reply-slot',
                                {'action': 'open', 'session': self.session, 'request': 'y',
                                 'question_seq': 1, 'device': self.device, 'answers': ['only'],
                                 'withdraw_unanswered': self.withdraw_unanswered,
                                 'withdraw_interrupted': self.withdraw_interrupted}, status=400)
        self.assertEqual(bad_answers['error']['code'], 'invalid_param')
        # 未知引用 404。
        self.assertEqual(self.call(self.main, '/reply-slot?session=bridge&slot=99',
                                   status=404)['error']['code'], 'reply_slot_not_found')
        self.assertEqual(self.call(self.guest,
                                   '/reply-device?session=bridge&slot=99&device=guest-1',
                                   status=404)['error']['code'], 'reply_slot_not_found')
        # 未知路由仍 404。
        status, _ = http_json(self.main, '/nope')
        self.assertEqual(status, 404)

    def test_queries_never_speak_and_carry_provenance(self):
        opened = self.opened
        self.install()
        self.answer(1)
        self.collect(status=202)
        # 查办不发声：嘉宾席与主台各自已知的有序实读原执。
        device = self.device_view()
        self.assertEqual([s['request'] for s in device['spoken']], ['answer-1'])
        self.assertEqual(device['spoken'][0]['origin']['source'], 'device')
        main_view = self.main_view()
        self.assertEqual([s['text'] for s in main_view['spoken']], ['那座桥'])
        # 撤问结清后，主台视图含答语与撤问辞，且原执保留各自出处。
        self.withdraw()
        settled = self.main_view()
        kinds = [(s['origin']['kind'], s['origin']['source']) for s in settled['spoken']]
        self.assertEqual(kinds, [('reply_answer', 'device'), ('reply_withdraw', 'main')])
        # 续读正文的普通原执不受影响。
        book = self.resume_and_close()
        body_entry = book['entries'][-1]
        self.assertEqual(body_entry['origin']['kind'], 'body')
        self.assertNotIn('source', body_entry['origin'])
