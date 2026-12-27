import datetime as dt
import importlib.util
import json
import unittest
from pathlib import Path

S = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("hub", S / "build-hub.py")
hub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hub)
TODAY = dt.date(2027, 1, 20)
U = "https://github.com/o/r/issues/1"


def issue(n, state="closed", **k):
    return {"number": n, "title": f"件{n}", "state": state, "html_url": U, "assignees": [], "milestone": None,
            "created_at": "2027-01-01T00:00:00Z", "closed_at": "2027-01-19T00:00:00Z" if state == "closed" else None, **k}


def model(issues=(), milestones=(), pulls=(), members=(), names=None):
    return hub.build_model({"issues": list(issues), "milestones": list(milestones), "pulls": list(pulls),
                            "members": list(members)}, names or {}, TODAY)


def page(m, template=None):
    return hub.render(template or hub.TEMPLATE.read_text(encoding="utf-8"), m, "o/r", "今")


class HubTest(unittest.TestCase):
    def test_empty_repository_renders(self):
        text = page(model(members=["a"]))
        self.assertIn("まだ Issue がありません", text)
        self.assertIn("第1話 五億円の融資事故", text)
        self.assertIn("まだ記帳がありません", text)
        self.assertNotIn("{{", text)

    def test_pr_and_not_planned_are_not_counted(self):
        m = model([issue(1), issue(2, pull_request={}), issue(3, state_reason="not_planned")])
        self.assertEqual((m["total"], m["done"]), (1, 1))

    def test_stage_state_follows_milestones(self):
        ms = [{"number": n, "title": t, "state": s, "due_on": None, "html_url": U, "closed_at": None}
              for n, t, s in [(1, "1 要求", "closed"), (2, "2 設計", "open"), (3, "3 実装", "open"), (4, "10 別", "open")]]
        self.assertEqual([s["state"] for s in model(milestones=ms)["stages"]],
                         ["approved", "now", "waiting", "none", "none"])

    def test_deadline_uses_japan_date(self):
        # UTC 1/18 15:00 = 日本時間 1/19 0:00 なので、1 日遅れ
        ms = {"number": 1, "due_on": "2027-01-18T15:00:00Z"}
        self.assertEqual([u["days"] for u in model([issue(1, "open", milestone=ms)])["urgent"]], [-1])

    def test_deadline_boundary_is_two_days(self):
        def days(d):
            return len(model([issue(1, "open", milestone={"number": 1, "due_on": f"2027-01-{d}T00:00:00Z"})])["urgent"])
        self.assertEqual((days(22), days(23)), (1, 0))

    def test_stage_deadline_countdown_and_memo(self):
        def ms(n, state, due, memo=None):
            return {"number": n, "title": f"{n} 段", "state": state, "html_url": U, "description": memo,
                    "due_on": due and f"2027-01-{due}T08:00:00Z", "closed_at": "2027-01-10T00:00:00Z" if state == "closed" else None}
        m = model(milestones=[ms(1, "closed", "08"), ms(2, "open", "19", "21:30 から<b>\n2行目"), ms(3, "open", "27"), ms(4, "open", None)])
        # 決裁済みと、まだ先の段階は「遅れ・期限が近い」に出さない
        self.assertEqual([(u["title"], u["days"]) for u in m["urgent"]], [("第2話 五文書の作成", -1)])
        text = page(m)
        for want in ("期限は 1/19、1日遅れです。", "あと7日", "21:30 から&lt;b&gt;", "期限未定", "5段階のうち 1段階が決裁済み"):
            self.assertIn(want, text)
        self.assertNotIn("2行目", text)
        self.assertNotIn("#0 ", text)

    def test_double_needs_twice_as_many_done_as_new(self):
        new = {"created_at": "2027-01-18T00:00:00Z"}
        self.assertTrue(model([issue(1), issue(2, **new)])["double"])
        self.assertFalse(model([issue(1, **new)])["double"])
        self.assertFalse(model()["double"])

    def test_titles_are_escaped_and_not_expanded(self):
        text = page(model([issue(1, title="<script>x</script>{{REPO}}")]))
        self.assertNotIn("<script>x", text)
        self.assertIn("{{REPO}}", text)

    def test_only_github_urls_become_links(self):
        self.assertEqual(hub.link("javascript:alert(1)", "a"), "a")

    def test_names_skip_placeholders(self):
        self.assertEqual(hub.load_names(), {k: v for k, v in hub.load_names().items() if k[0] not in "_<"})

    def test_pages_are_joined(self):
        self.assertEqual(hub.parse_pages("[1,2]\n[3]"), [1, 2, 3])
        self.assertEqual(hub.parse_pages("[]"), [])

    def test_recovered_amount(self):
        self.assertEqual([hub.yen(n) for n in (0, 34615, 50000)], ["0万円", "3億4615万円", "5億円"])
        self.assertIn("<b>2億5000万円</b>", page(model([issue(1), issue(2, "open")])))

    def test_story_ends_when_all_stages_are_approved(self):
        ms = [{"number": n, "title": f"{n} 段", "state": "closed", "due_on": None, "html_url": U, "closed_at": None} for n in range(1, 6)]
        self.assertIn("最終話 完", page(model(milestones=ms)))

    def test_named_members_appear_before_accepting_invitation(self):
        m = model(members=["re-ji-tech0"], names=hub.load_names())
        self.assertEqual([p["name"] for p in m["people"]], ["レージ", "こみー", "ひろ"])

    def test_setup_page_is_filled(self):
        text = hub.render_setup(hub.SETUP.read_text(encoding="utf-8"), "o/r")
        self.assertNotIn("{{", text)
        self.assertIn("gh repo clone o/r", text)

    def test_footer_matches_where_it_is_read(self):
        t = hub.TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("python scripts/build-hub.py", hub.render(t, model(), "o/r", "今"))
        self.assertIn("毎朝6時に作り直します", hub.render(t, model(), "o/r", "今", public=True))

    def test_sample_renders(self):
        d = json.loads(hub.SAMPLE.read_text(encoding="utf-8"))
        self.assertIn("倍返し達成", page(hub.build_model(d, {}, hub.jst(d["now"]).date())))


if __name__ == "__main__":
    unittest.main()
