import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from svn_extractor import parse_date, parse_svn_log  # noqa: E402

KST = datetime.timezone(datetime.timedelta(hours=9))
DAY = datetime.date(2026, 12, 11)


def log_xml(*entries):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<log>' + ''.join(entries) + '</log>').encode('utf-8')


def entry(rev, date, author='sylee', msg='msg', paths=()):
    author_xml = f'<author>{author}</author>' if author is not None else ''
    paths_xml = ''.join(f'<path action="{a}" kind="file">{p}</path>' for a, p in paths)
    msg_xml = f'<msg>{msg}</msg>' if msg else '<msg/>'
    return (f'<logentry revision="{rev}">{author_xml}<date>{date}</date>'
            f'<paths>{paths_xml}</paths>{msg_xml}</logentry>')


class ParseDateTest(unittest.TestCase):
    def test_parse_date_valid(self):
        self.assertEqual(parse_date(' 2026-12-11 '), DAY)

    def test_parse_date_invalid(self):
        for text in ('2026-13-01', '20261211', '', '2026/12/11'):
            self.assertIsNone(parse_date(text), text)


class ParseSvnLogTest(unittest.TestCase):
    def test_kst_morning_commit_kept(self):
        xml = log_xml(entry(100, '2026-12-10T23:30:00.000000Z'))
        res = parse_svn_log(xml, DAY, DAY, tz=KST)
        self.assertEqual([r['revision'] for r in res], [100])
        self.assertEqual(res[0]['time'].hour, 8)

    def test_revision_before_range_dropped(self):
        xml = log_xml(entry(99, '2026-12-10T14:00:00.000000Z'))
        self.assertEqual(parse_svn_log(xml, DAY, DAY, tz=KST), [])

    def test_sorted_desc_and_fields(self):
        xml = log_xml(
            entry(101, '2026-12-11T01:00:00.000000Z', msg='old'),
            entry(102, '2026-12-11T02:00:00.000000Z', msg='첫 줄\n둘째 줄',
                  paths=(('M', '/trunk/a.java'), ('A', '/trunk/b.xml'))),
        )
        res = parse_svn_log(xml, DAY, DAY, tz=KST)
        self.assertEqual([r['revision'] for r in res], [102, 101])
        self.assertEqual(res[0]['paths'], [('M', '/trunk/a.java'), ('A', '/trunk/b.xml')])
        self.assertEqual(res[0]['message'], '첫 줄\n둘째 줄')
        self.assertEqual(res[0]['author'], 'sylee')

    def test_empty_msg_and_author(self):
        xml = log_xml(entry(5, '2026-12-11T01:00:00.000000Z', author=None, msg=''))
        res = parse_svn_log(xml, DAY, DAY, tz=KST)
        self.assertEqual(res[0]['author'], '')
        self.assertEqual(res[0]['message'], '')


if __name__ == '__main__':
    unittest.main()
