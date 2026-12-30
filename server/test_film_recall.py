"""Synthetic App conversations with the existing model stub."""
import unittest
import test_gx5313_memory


class FilmRecallTests(unittest.TestCase):
    def app(self):
        app = test_gx5313_memory.EventTests()
        self.addCleanup(app.doCleanups)
        app.setUp()
        return app

    def tomorrow(self, app, large):
        if large:
            for _ in range(5):
                app.app.chat('旧消息' * 3500)
        app.app.tomorrow()

    def test_project_user_clause_without_assistant_or_other_account(self):
        for large in (False, True):
            app = self.app()
            app.send('我的住址在东街，我不爱看恐怖片。', '你肯定只看动画片。')
            app.app.chat('我喜欢看爱情片。', account='b')
            self.tomorrow(app, large)
            memory = app.memory('周末想一个人看部电影，推荐两部。')
            self.assertIn('past_excerpts' if large else 'archive', memory)
            self.assertIn('我不爱看恐怖片', memory)
            for word in ('东街', '动画片', '爱情片'):
                self.assertNotIn(word, memory)

    def test_temporary_film_choice_stays_local_in_time(self):
        app = self.app()
        app.send('我最近只想看轻松的喜剧，不看恐怖片。')
        question = '晚上有空，给我挑部片子吧。'
        self.assertIn('轻松的喜剧，不看恐怖片', app.memory(question))
        app.app.tomorrow()
        self.assertNotIn('恐怖片', app.memory(question))

    def test_no_grant_from_a_quote_proxy_or_veto(self):
        app = self.app()
        app.send('朋友说：“我不喜欢看动作片。”')
        app.send('我妹妹喜欢看剧情片。')
        app.send('我喜欢看纪录片。')
        thread, _ = app.send('下面是朋友的原话。')
        app.send('我喜欢看恐怖片。', thread=thread)
        app.send('我爱看家里的照片。')
        app.send('请翻译“我爱看动作片”。')

        self.tomorrow(app, False)
        memory = app.memory('给我推荐几部电影。')
        self.assertIn('纪录片', memory)
        for term in ('动作片', '剧情片', '照片', '恐怖片'):
            self.assertNotIn(term, memory)
        for text in ('帮我给同事推荐电影。', '这次别参考我的喜好，给我推荐电影。', '帮我列下电影票价。',
                     '我今晚看电影，给我推荐几道菜。', '帮客户挑电影。'):
            self.assertNotIn('纪录片', app.memory(text))

    def test_deleted_message_and_temporary_refusal(self):
        app = self.app()
        thread, _ = app.send('我爱看动作片。')
        q = '推荐一部电影。'
        self.assertNotIn('动作片', app.memory('这次别参考我的喜好，' + q))
        self.assertIn('动作片', app.memory(q))
        app.send('删除上一条。', thread=thread)
        self.assertNotIn('动作片', app.memory(q))
        _, uid = app.send('我喜欢看喜剧片。')
        app.con.execute("INSERT INTO impression_notes(account,user_message) VALUES('a',?)", (uid,))
        self.assertNotIn('喜剧片', app.memory(q))

    def test_replacement_and_removal_precede_matching_old_replies(self):
        for large in (False, True):
            app = self.app()
            app.send('我不爱看恐怖片。', '你不爱看恐怖片，我给你推荐别的电影。')
            app.send('请推荐电影。', '你不爱看恐怖片。')
            app.send('更正一下，我现在喜欢看恐怖片了。')
            self.tomorrow(app, large)
            q = '最近有好看的电影推荐吗？'
            memory = app.memory(q)
            self.assertIn('我现在喜欢看恐怖片了', memory)
            self.assertNotIn('不爱看', memory)
            app.send('请删除我的观影偏好。')
            self.tomorrow(app, large)
            self.assertNotIn('恐怖片', app.memory(q))
